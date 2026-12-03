# تقرير المرحلة التاسعة — حزمة Windows (المجلد الجاهز)

**التاريخ:** 2026-12-01 · **الأساس:** `3dea213` (الجولة 8.1) · **المرجع:** `IMPLEMENTATION_ROADMAP.md` §Phase 9، ADR-035، ADR-029

## 0. الخلاصة بصدق

كل ما تطلبه المرحلة **مكتوب ومختبر** — سكربت البناء، المواصفة، الأيقونة، zip، القياسات، فحص Defender، اختبار Smoke كامل — و**نجح فعلياً على Linux** بالمواصفة نفسها (PyInstaller onedir) دون شبكة ومن مسار يحتوي أحرفاً عربية ومسافات، ونجحت اختبارات المتصفح (phase5، phase7، phase8، phase8_1) على النسخة المجمعة.

**لم يُنتج `DataGuardExcel.exe` بعد:** PyInstaller لا يبني لـ Windows من Linux، ولا يتوفر جهاز Windows في بيئة العمل. البناء والاختبار على Windows جاهزان بأمر واحد (§5) أو تلقائياً عبر GitHub Actions (`.github/workflows/package.yml`، Runner `windows-latest`). معايير الخروج الخاصة بـ Windows تبقى **⏳ حتى أول تشغيل هناك**.

## 1. ما نُفّذ

| المهمة (الخارطة) | التنفيذ |
|---|---|
| `scripts/windows/build_package.ps1` | يعمل على Windows PowerShell 5.1 و 7: `npm ci` + `npm run build` ← فحص عدم وجود مراجع خارجية ← بيئة بناء من `backend/requirements-build.lock` (التشغيل + PyInstaller 6.22.3، بتجزئات، مقيدة بنسخ `requirements.lock` نفسها) ← PyInstaller ← `README.txt` (عربي/إنجليزي، UTF-8 BOM) + `THIRD_PARTY_LICENSES.md` ← توقيع اختياري (`-CertThumbprint`) ← فحص Defender ← zip + SHA-256 ← `build-info.json` (الإصدار، الالتزام، الحجم، عدد الملفات، زمن البناء، نتيجة Defender). فُحص بمحلل PowerShell وPSScriptAnalyzer (0 أخطاء تحليل). |
| PyInstaller `--onedir` | `packaging/DataGuardExcel.spec`: نافذة طرفية (`console=True`)، بلا UPX، بلا فك ضغط في TEMP (أقل إثارة لبرامج الحماية — RM-06). الناتج: `DataGuardExcel\DataGuardExcel.exe` + `_internal\` (Python + الخادم + `web\`). ترحيلات Alembic تُشحن كمصادر لأن Alembic يقرأ `versions/*.py` وقت التشغيل. |
| مجلد البيانات `%LOCALAPPDATA%\DataGuardExcel\data` | موجود منذ Phase 2 في `config.py`؛ أضيفت اختبارات له وللمسار داخل الحزمة، والـ Smoke يتحقق أن الخادم يستخدمه وأنه لا يُكتب شيء داخل مجلد البرنامج. |
| أيقونة واسم | `packaging/assets/DataGuardExcel.ico` (درع + علامة صح، 16–256 px) يولدها `make_icon.py` بالمكتبة القياسية فقط؛ مورد VERSIONINFO («DataGuard Excel»، الإصدار من `APP_VERSION`). |
| zip للتوزيع | `DataGuardExcel-<ver>-win-x64.zip` يحتوي المجلد `DataGuardExcel\` بأسماء UTF-8، مع ملف `.sha256`. |
| قياس الحجم وزمن الإقلاع | في `build-info.json` و`smoke-report.json` (§3). |
| فحص Defender | `MpCmdRun -Scan -ScanType 3 -File <المجلد> -DisableRemediation`؛ وجود تهديد يُفشل البناء. |

### تحسينات المشغّل (من متطلبات Windows)

1. **إغلاق النافذة = إيقاف منظم:** معالج `SetConsoleCtrlHandler` يحوّل إغلاق النافذة/تسجيل الخروج/إيقاف الجهاز/Ctrl+Break إلى إيقاف منظم، وينتظر حتى 4 ثوانٍ انتهاء الخادم قبل أن ينهي Windows العملية (مع `timeout_graceful_shutdown=3` حتى لا ينتظر اتصالات المتصفح الخاملة).
2. **إصلاح خلل حقيقي:** Uvicorn كان يعيد رفع SIGTERM/SIGBREAK بعد الإيقاف فيقتل العملية **قبل** حذف `instance.json`. أصبح الإيقاف ينتهي بخروج عادي (رمز 0) مع التنظيف. اختبار انحدار جديد.
3. **الرسائل العربية لا تُسقط المشغّل:** عند إعادة توجيه المخرجات على Windows (صفحة ترميز ANSI) تُفتح المخرجات بـ UTF-8.
4. **عند فشل الإقلاع** في النسخة المجمعة تبقى النافذة مفتوحة («اضغط Enter للإغلاق») لقراءة السبب. عنوان النافذة «DataGuard Excel».

## 2. معايير الخروج

| المعيار | Linux (المواصفة نفسها) | Windows |
|---|---|---|
| فك المجلد وتشغيله ← رابط الدخول ← المتصفح | ✅ (`--no-browser` + فتح الرابط) | ⏳ |
| استيراد ← تعديل ← حفظ ← تصدير | ✅ API (Smoke) + ✅ المتصفح (E2E phase8 على الحزمة) | ⏳ |
| إغلاق نافذة التشغيل ينهي الخادم | ✅ SIGTERM: يتوقف خلال 0.2 ث، المنفذ يُغلق، `instance.json` يُحذف | ⏳ Ctrl+Break آلياً (المعالج نفسه)؛ زر X يدوياً |
| تشغيل ثانٍ يفتح النسخة العاملة | ✅ يخرج بـ 0 خلال 1.7 ث، نفس المنفذ، رابط جديد يعمل، خادم واحد | ⏳ (فرع `msvcrt` لم يُختبر) |
| J بلا شبكة | ✅ داخل `unshare -rn` (لا شبكة إلا loopback)؛ E2E: 0 طلبات خارجية | ⏳ (جدار حماية يحجب exe) |
| لا منافذ خارج loopback | ✅ `LISTEN 127.0.0.1:<port>` فقط | ⏳ |
| مسار بأحرف عربية ومسافات | ✅ `…/مجلد اختبار DataGuard/DataGuardExcel` + بيانات في `…/بيانات محلية/…` | ⏳ |
| مجلد البرنامج للقراءة فقط | ✅ (POSIX، أذونات مزالة) | ⏳ |
| فحص Defender | — | ⏳ |

## 3. الأرقام (Linux x86_64، للمقارنة فقط)

| | القيمة |
|---|---|
| حجم المجلد | **145 MB**، 219 ملفاً |
| الأرشيف (tar.gz) | **60.6 MB** |
| زمن البناء | 41 ث |
| الإقلاع الأول حتى رابط الدخول | **1.5–1.7 ث** (يشمل إنشاء قاعدة البيانات) |
| إعادة التشغيل | 1.5–1.7 ث؛ الجاهزية بعد الرابط ≈ 0.01 ث |

المتوقع على Windows: حجم مقارب (أكبر مكوناته numpy+OpenBLAS ≈ 37 MB، وlibpython، وlxml، وrapidfuzz)، وإقلاع أبطأ في أول تشغيل بسبب فحص Defender للملفات.

## 4. الاختبارات والبوابات

| البوابة | النتيجة |
|---|---|
| ruff / format / mypy / import-linter (7) | ✅ |
| pytest | **592 passed**, 3 skipped (كان 579؛ +12 `test_packaging_runtime.py`، +1 SIGTERM) |
| vitest | 64 passed (الواجهة لم تتغير) |
| التراخيص | ✅ (PyInstaller أداة بناء خارج اعتماديات التشغيل؛ مُحمّل الإقلاع GPL مع استثناء التوزيع — موثق في `THIRD_PARTY_LICENSES.md`) |
| Smoke الحزمة (Linux، بلا شبكة) | ✅ **32/32 فحصاً** — `docs/reports/phase9-e2e/linux-smoke-report.json` |
| E2E المتصفح على الحزمة (بلا شبكة، مسار عربي) | ✅ phase5، phase7، phase8، phase8_1 — 0 أخطاء طرفية، 0 طلبات خارجية |
| E2E العادي (phase8) بعد تعديل المشغّل | ✅ |
| PowerShell | 0 أخطاء تحليل؛ PSScriptAnalyzer: تحذيرات Write-Host فقط |

لقطات: `docs/reports/phase9-e2e/01-package-export.png` (تصدير من الحزمة)، `02-package-editor.png`.

## 5. التشغيل على Windows (المطلوب منك)

**الخيار أ — GitHub Actions:** ارفع المستودع إلى GitHub وشغّل workflow **package** (أو افتح PR). يبني على `windows-latest` ويشغّل الـ Smoke دون شبكة ويرفع zip و`build-info.json` و`smoke-report.json` كـ artifact.

**الخيار ب — جهاز Windows 10/11 x64:**
```powershell
scripts\windows\setup.ps1                 # مرة واحدة (Python 3.13، Node 24، uv)
scripts\windows\build_package.ps1         # ينتج release\DataGuardExcel-0.1.0-win-x64.zip
scripts\windows\smoke_package.ps1         # من PowerShell بصلاحيات المسؤول (لحجب الشبكة)
```
ثم فحص يدوي قصير (لا يمكن أتمتته): فك zip في مجلد مثل «سطح المكتب\برنامج البيانات» ← انقر `DataGuardExcel.exe` مرتين ← يفتح المتصفح ← انقر مرة ثانية ← يفتح التبويب على النسخة نفسها ← أغلق النافذة السوداء بزر X ← يتوقف (التبويب يعرض خطأ اتصال). أرسل لي `build-info.json` و`smoke-report.json` ونتيجة الفحص اليدوي.

## 6. حدود معروفة

- لا ملف exe ولا قياسات Windows بعد (§0).
- البرنامج غير موقّع رقمياً: SmartScreen سيحذّر عند أول تشغيل («مزيد من المعلومات» ← «تشغيل على أي حال»). التوقيع جاهز في السكربت عند توفر شهادة.
- حجب الشبكة في الـ Smoke يحتاج صلاحيات المسؤول؛ دونها يُسجَّل «not enforced».
- pandas مُعلن في اعتماديات التشغيل لكنه غير مستخدم (لا يُشحن)؛ يمكن حذفه من `pyproject.toml` لاحقاً.
- مستمر: EV-01/02/03/05 تحتاج Excel 365؛ ملفات golden فارغة؛ الملف الحقيقي «نموذج تسجيل وحصر البيانات.xlsx» لم يصل.

## 7. الملفات

`packaging/` (spec، entry، README، NOTICES، الأيقونة ومولدها) · `scripts/windows/build_package.ps1` · `scripts/windows/smoke_package.ps1` · `scripts/build_package.sh` · `scripts/package_smoke.py` · `.github/workflows/package.yml` · `backend/requirements-build.lock` · `backend/app/launcher.py` · `backend/tests/unit/test_packaging_runtime.py` · `scripts/e2e/run.sh` (`DG_BIN`، `SHOTS_DIR`).
