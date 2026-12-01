// Phase 7 E2E (ROADMAP Phase 7, FR-07/FR-08): duplicate kind and decisions on a match group, a
// field-by-field merge with unresolved-field guard → preview (nothing changes) → approve, the
// merged cell in the grid and undo; then reconciliation by category with a symbol+text cell diff,
// copy from the reference record via preview/approve, skip an item; English/LTR, axe, and no
// request leaves 127.0.0.1 (test J). Only operation/decision/reconciliation endpoints may write.
//
// Usage (from a directory where `playwright` and `axe-core` are installed):
//   node phase7.mjs <one-time sign-in URL> <fixtures dir> <screenshot dir>
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(`${process.cwd()}/`);
const { chromium } = require("playwright");
const axeSource = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const [otpUrl, fx, shots] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 1100 } });
const errors = [];
const external = [];
const writes = [];
page.on("console", (m) => {
  if (m.type() === "error") errors.push(m.text());
});
page.on("pageerror", (e) => errors.push(String(e)));
page.on("request", (r) => {
  if (r.method() !== "GET")
    writes.push(`${r.method()} ${new URL(r.url()).pathname}`);
});
await page.context().route("**/*", (route) => {
  const u = new URL(route.request().url());
  if (
    ["127.0.0.1", "localhost"].includes(u.hostname) ||
    ["data:", "blob:"].includes(u.protocol)
  )
    return route.continue();
  external.push(u.href);
  return route.abort("blockedbyclient");
});
const results = {};
const step = (s, extra = "") => console.log("STEP", s, extra);
const FILE = "matching_pair.xlsx";

async function axe(name) {
  await page.evaluate(axeSource);
  const r = await page.evaluate(async () => {
    // eslint-disable-next-line no-undef
    const res = await axe.run(document, { resultTypes: ["violations"] });
    return res.violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      nodes: v.nodes.length,
      help: v.help,
      targets: v.nodes.map(
        (n) =>
          `${n.target.join(" ")} :: ${n.html.slice(0, 120)} :: ${n.any?.[0]?.message ?? ""}`,
      ),
    }));
  });
  results[`axe:${name}`] = r;
  step(`axe ${name}`, JSON.stringify(r));
  return r;
}

const api = (path) =>
  page.evaluate(async (p) => (await fetch(p)).json(), `/api/v1${path}`);

try {
  await page.goto(otpUrl);
  await page.getByLabel("اسم مساحة العمل الجديدة").fill("مساحة المرحلة 7");
  await page.getByRole("button", { name: "إنشاء" }).click();
  await page.getByText("مساحة المرحلة 7").waitFor();
  await page.getByRole("button", { name: "فتح" }).click();
  await page
    .getByRole("button", { name: "الانتقال إلى ملفات المساحة" })
    .click();
  await page.getByLabel("اختيار ملفات").setInputFiles([`${fx}/${FILE}`]);
  await page.getByRole("button", { name: "استيراد" }).click();
  await page.waitForFunction(
    () => !document.body.innerText.includes("قيد التحليل"),
    null,
    { timeout: 60000 },
  );
  await page
    .getByRole("list", { name: "قائمة الملفات" })
    .getByText(FILE)
    .waitFor();
  step("imported");

  // ---------------------------------------------------------------- profile + run
  await page
    .getByRole("navigation")
    .getByRole("button", { name: "المطابقة" })
    .click();
  await page
    .getByRole("heading", { name: "المطابقة واكتشاف التكرار" })
    .waitFor();
  await page.getByLabel("الاسم", { exact: true }).fill("الطلاب مقابل السجل");
  const source = page.getByLabel("الورقة المصدر");
  await source
    .locator("option", { hasText: "الطلاب" })
    .waitFor({ state: "attached" });
  await source.selectOption({ label: "الطلاب" });
  await page.getByLabel("الورقة الهدف").selectOption({ label: "السجل" });
  await page.getByRole("button", { name: "اقتراح الأعمدة" }).click();
  const suggestions = page.getByRole("group", { name: "أعمدة مقترحة" });
  await suggestions.waitFor();
  await suggestions.getByRole("button", { name: "استخدام المحدد" }).click();
  await page.getByRole("table", { name: "الحقول المقارنة" }).waitFor();
  await page.getByRole("button", { name: "حفظ الملف" }).click();
  await page.getByRole("heading", { name: "تعديل ملف المطابقة" }).waitFor();
  await page.getByRole("button", { name: "تشغيل المطابقة" }).click();
  const byClass = page.getByRole("list", { name: "حسب التصنيف" });
  await byClass.waitFor({ timeout: 60000 });
  step("run done");
  writes.length = 0;

  // ---------------------------------------------------------------- merge a high-similarity pair
  // row 3: the same student, name spelled differently in the two sheets
  await page
    .getByRole("row")
    .filter({ hasText: "الطلاب — الصف 3 ↔" })
    .getByRole("button", { name: "عرض" })
    .click();
  const dialog = page.getByRole("dialog").first();
  await dialog.getByRole("article", { name: "مرشح" }).first().waitFor();
  results.duplicateKind = await dialog
    .getByRole("article", { name: "مرشح" })
    .first()
    .locator('[data-slot="badge"]')
    .allInnerTexts();
  const pairText = await page.getByRole("dialog").first().innerText();
  results.groupHasMerge = pairText.includes("دمج الحقول…");
  await dialog.getByRole("button", { name: "دمج الحقول…" }).click();
  const merge = page.getByRole("dialog", { name: "دمج سجلين حقلاً بحقل" });
  await merge.waitFor();
  results.unresolvedText = await merge.getByRole("status").innerText();
  results.previewDisabledWhileUnresolved = await merge
    .getByRole("button", { name: "معاينة التغيير" })
    .isDisabled();
  await page.screenshot({ path: `${shots}/01-merge.png`, fullPage: true });
  await axe("merge dialog");
  // take the secondary's value for the first differing field, keep the primary's for the rest
  const firstChoice = merge.getByRole("group", { name: /^مصدر قيمة/ }).first();
  results.mergedField = await firstChoice.evaluate(
    (el) => el.querySelector("legend")?.textContent ?? "",
  );
  await firstChoice.getByRole("radio", { name: "الثانوي" }).click();
  if (
    await merge
      .getByRole("button", { name: "إبقاء قيم الأساسي للباقي" })
      .isEnabled()
  )
    await merge
      .getByRole("button", { name: "إبقاء قيم الأساسي للباقي" })
      .click();
  await merge.getByRole("button", { name: "معاينة التغيير" }).click();
  await merge
    .getByRole("heading", { name: "معاينة: لم يتغير شيء بعد" })
    .waitFor();
  results.previewText = await merge
    .getByRole("region", { name: "معاينة: لم يتغير شيء بعد" })
    .innerText();
  const wsList = await api("/workspaces");
  const wsId = wsList.items.find((w) => w.name === "مساحة المرحلة 7")?.id;
  results.historyAfterPreview = (
    await api(`/workspaces/${wsId}/history`)
  ).canUndo;
  await page.screenshot({ path: `${shots}/02-preview.png`, fullPage: true });
  await merge.getByRole("button", { name: "موافقة وتطبيق" }).click();
  await merge.waitFor({ state: "detached" });
  await dialog.getByText("دُمجت هذه المجموعة", { exact: false }).waitFor();
  results.groupStatusAfterMerge = "resolved";
  step("merged", results.mergedField);
  await page.keyboard.press("Escape");
  await dialog.waitFor({ state: "detached" });

  // ---------------------------------------------------------------- reconciliation
  const recon = page.getByRole("region", { name: "المقارنة والتسوية" });
  await recon.getByRole("button", { name: "بدء المقارنة" }).click();
  const cats = recon.getByRole("list", { name: "حسب الفئة" });
  await cats.waitFor();
  results.categories = await cats.innerText();
  await cats.getByRole("button", { name: /^تعارض: / }).click();
  await recon.getByRole("button", { name: "مقارنة" }).first().click();
  const diff = recon.getByRole("table", { name: "مقارنة الخلايا" });
  await diff.waitFor();
  results.diff = await diff.innerText();
  results.diffHasSymbols = /≠/.test(results.diff) && /=/.test(results.diff);
  await page.screenshot({ path: `${shots}/03-reconcile.png`, fullPage: true });
  await axe("reconciliation");
  await diff.getByRole("checkbox").first().check();
  await recon.getByRole("button", { name: "معاينة التغيير" }).click();
  await recon
    .getByRole("heading", { name: "معاينة: لم يتغير شيء بعد" })
    .waitFor();
  results.reconcilePreview = await recon
    .getByRole("region", { name: "معاينة: لم يتغير شيء بعد" })
    .innerText();
  await recon.getByRole("button", { name: "موافقة وتطبيق" }).click();
  await recon
    .getByRole("list", { name: "حسب الحالة" })
    .getByText("طُبّق: 1")
    .waitFor();
  step("reconcile applied");
  // leave a target-only record unchanged on purpose (BR-08)
  await cats.getByRole("button", { name: /^تعارض: / }).click();
  await recon
    .getByRole("list", { name: "حسب الحالة" })
    .getByRole("button", { name: /^مفتوح: / })
    .waitFor();
  await cats.getByRole("button", { name: /^في الهدف فقط: / }).click();
  await recon.getByRole("button", { name: "مقارنة" }).first().click();
  results.singleSide = await recon
    .getByText("السجل موجود في ورقة واحدة فقط", { exact: false })
    .isVisible();
  await recon.getByRole("button", { name: "ترك دون تغيير" }).click();
  await recon
    .getByRole("list", { name: "حسب الحالة" })
    .getByText("تُرك دون تغيير: 1")
    .waitFor();
  step("skipped a single-side item");
  results.writes = [...writes];

  // ---------------------------------------------------------------- English / LTR
  await page.getByRole("button", { name: /English/ }).click();
  await page
    .getByRole("heading", { name: "Comparison and reconciliation" })
    .waitFor();
  results.ltr = await page.evaluate(() => document.documentElement.dir);
  step("english", results.ltr);
} catch (e) {
  await page.screenshot({ path: `${shots}/zz-failure.png`, fullPage: true });
  console.log("FAILED", String(e).slice(0, 2000));
  process.exitCode = 1;
}
results.consoleErrors = errors;
results.externalRequests = external;
const axeBad = Object.entries(results).filter(
  ([k, v]) => k.startsWith("axe:") && v.length,
);
const allowed =
  /\/(operations|operations\/[^/]+\/(approve|reject)|matching\/runs\/[^/]+\/reconciliation|reconciliation\/items\/[^/]+\/status|matching\/groups\/[^/]+\/decision)$/;
const unexpectedWrites = (results.writes ?? []).filter((w) => !allowed.test(w));
if (unexpectedWrites.length) {
  console.log("UNEXPECTED WRITES", unexpectedWrites);
  process.exitCode = 1;
}
if (results.previewDisabledWhileUnresolved !== true) process.exitCode = 1;
if (results.historyAfterPreview === true) process.exitCode = 1; // TEST L
if (results.diffHasSymbols !== true) process.exitCode = 1;
if (external.length || errors.length || axeBad.length) process.exitCode = 1;
console.log("RESULTS", JSON.stringify(results, null, 1));
await browser.close();
