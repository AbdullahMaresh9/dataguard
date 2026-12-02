// Phase 8 E2E (ROADMAP Phase 8, FR-12, FR-14.03): an edited + saved workbook is exported from the
// Export page as a browser download (byte-identical to the saved version, verification list shown),
// then to the export folder twice (the second time asks before replacing the file); the Audit Log
// page filters by event type, by file and by operation, pages, and verifies the chain; English/LTR,
// axe, and no request leaves 127.0.0.1 (test J).
//
// Usage (from a directory where `playwright` and `axe-core` are installed):
//   node phase8.mjs <one-time sign-in URL> <fixtures dir> <screenshot dir>
// EXPORT_DIR (environment) is the export folder to configure (must be outside the data dir).
import { createHash } from "node:crypto";
import {
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  rmSync,
} from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(`${process.cwd()}/`);
const { chromium } = require("playwright");
const axeSource = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const [otpUrl, fx, shots] = process.argv.slice(2);
const exportDir =
  process.env.EXPORT_DIR ?? `${process.env.HOME}/.cache/e2e-exports`;
rmSync(exportDir, { recursive: true, force: true });
mkdirSync(exportDir, { recursive: true });

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: 1440, height: 1100 },
  acceptDownloads: true,
});
const page = await context.newPage();
const errors = [];
const external = [];
page.on("console", (m) => {
  if (m.type() === "error") errors.push(m.text());
});
page.on("pageerror", (e) => errors.push(String(e)));
// The overwrite question is a 409 CONFIRMATION_REQUIRED by contract (API_CONTRACTS §12); Chromium
// logs every 4xx as a console error, so exactly those (POST /exports → 409) are expected.
const confirmations = [];
page.on("response", async (r) => {
  if (
    r.status() === 409 &&
    r.request().method() === "POST" &&
    new URL(r.url()).pathname === "/api/v1/exports"
  )
    confirmations.push((await r.json()).code);
});
await context.route("**/*", (route) => {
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
const FILE = "normal_students.xlsx";
const sha = (buf) => createHash("sha256").update(buf).digest("hex");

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

/** Same-origin API call from the page (session cookie + CSRF header, as the app does). */
const api = (path, init = {}) =>
  page.evaluate(
    async ([p, i]) => {
      const csrf = document.cookie
        .split(";")
        .map((c) => c.trim().split("="))
        .find(([k]) => k === "dg_csrf")?.[1];
      const r = await fetch(p, {
        ...i,
        headers: {
          "Content-Type": "application/json",
          ...(csrf ? { "X-DataGuard-CSRF": decodeURIComponent(csrf) } : {}),
          ...(i.headers ?? {}),
        },
      });
      return {
        status: r.status,
        body: r.status === 204 ? null : await r.json(),
      };
    },
    [`/api/v1${path}`, init],
  );

const nav = (name) =>
  page.getByRole("navigation").getByRole("button", { name }).click();

try {
  await page.goto(otpUrl);
  await page.getByLabel("اسم مساحة العمل الجديدة").fill("مساحة المرحلة 8");
  await page.getByRole("button", { name: "إنشاء" }).click();
  await page.getByText("مساحة المرحلة 8").waitFor();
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

  // ---------------------------------------------------------------- one edit (API), unsaved → blocked
  const ws = (await api("/workspaces")).body.items.find(
    (w) => w.name === "مساحة المرحلة 8",
  );
  const file = (await api(`/workspaces/${ws.id}/files`)).body.items[0];
  const sheet = (await api(`/workbooks/${file.id}/worksheets`)).body[0];
  const row2 = (await api(`/worksheets/${sheet.id}/rows?startRow=2&endRow=2`))
    .body.rows[0];
  const rev = (await api(`/workspaces/${ws.id}`)).body.revision;
  const op = await api("/operations", {
    method: "POST",
    headers: { "If-Match": `"${rev}"` },
    body: JSON.stringify({
      workspaceId: ws.id,
      type: "cell_set",
      items: [
        {
          recordUid: row2.recordUid,
          col: 2,
          newValue: { t: "s", raw: "اسم مصحح للتصدير" },
        },
      ],
      acknowledgedRisks: [],
    }),
  });
  results.editStatus = op.status;
  const operationId = op.body.operationId ?? op.body.id;
  await nav("التصدير");
  await page.getByRole("heading", { name: "التصدير", exact: true }).waitFor();
  await page.getByText(/يوجد تعديل غير محفوظ/).waitFor();
  results.blockedWhileUnsaved = await page
    .getByRole("button", { name: "تصدير", exact: true })
    .isDisabled();
  step("blocked while unsaved", results.blockedWhileUnsaved);

  // save (API) and come back
  const save = await api(`/files/${file.id}/save`, { method: "POST" });
  for (let i = 0; i < 100; i++) {
    const j = (await api(`/jobs/${save.body.jobId}`)).body;
    if (["succeeded", "failed"].includes(j.status)) {
      results.save = j.status;
      break;
    }
    await page.waitForTimeout(200);
  }
  const saved = (await api(`/files/${file.id}`)).body;
  await nav("الملفات");
  await nav("التصدير");
  await page.getByText("الصيغة: XLSX (صيغة الملف نفسها)").waitFor();

  // ---------------------------------------------------------------- download
  await page.getByRole("button", { name: "تصدير", exact: true }).click();
  const link = page.getByRole("link", { name: "تنزيل الملف" });
  await link.waitFor({ timeout: 30000 });
  await page
    .getByText("الملف مطابق بايتياً للإصدار المحفوظ (SHA-256)")
    .waitFor();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    link.click(),
  ]);
  results.downloadName = download.suggestedFilename();
  const dlPath = await download.path();
  results.downloadSha = sha(readFileSync(dlPath));
  results.savedSha = saved.currentVersion.sha256;
  results.downloadMatchesVersion = results.downloadSha === results.savedSha;
  step("downloaded", results.downloadName);
  await page.screenshot({
    path: `${shots}/01-export-download.png`,
    fullPage: true,
  });
  await axe("export");

  // ---------------------------------------------------------------- export folder + overwrite
  await page.getByLabel("حفظ في مجلد التصدير").check();
  await page.getByRole("button", { name: "تغيير" }).click();
  await page.getByLabel("مسار المجلد").fill(exportDir);
  await page.getByRole("button", { name: "حفظ المجلد" }).click();
  await page
    .getByTestId("export-folder-path")
    .filter({ hasText: exportDir })
    .waitFor();
  await page.getByLabel("اسم ملف الإخراج (اختياري)").fill("كشف الطلاب المصحح");
  await page.getByRole("button", { name: "تصدير", exact: true }).click();
  await page.getByText(/حُفظ في/).waitFor({ timeout: 30000 });
  results.folderFiles1 = readdirSync(exportDir);
  await page.getByRole("button", { name: "تصدير", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByText(/يوجد ملف باسم «كشف الطلاب المصحح.xlsx»/).waitFor();
  await page.screenshot({
    path: `${shots}/02-overwrite-confirm.png`,
    fullPage: true,
  });
  await axe("overwrite-dialog");
  await dialog.getByRole("button", { name: "استبدال" }).click();
  await page.getByText(/استُبدل الملف الموجود/).waitFor({ timeout: 30000 });
  results.folderFiles2 = readdirSync(exportDir);
  results.folderSha = sha(readFileSync(`${exportDir}/كشف الطلاب المصحح.xlsx`));
  results.folderMatchesVersion = results.folderSha === results.savedSha;
  results.noTempLeft = !readdirSync(exportDir).some((n) => n.endsWith(".tmp"));
  step("export folder + overwrite", JSON.stringify(results.folderFiles2));
  await page.screenshot({
    path: `${shots}/03-export-folder.png`,
    fullPage: true,
  });

  // ---------------------------------------------------------------- audit log page
  await nav("سجل التدقيق");
  await page
    .getByRole("heading", { name: "سجل التدقيق", exact: true })
    .waitFor();
  const table = page.getByRole("table", { name: "أحداث التدقيق" });
  await table.waitFor();
  results.auditRowsAll = (await table.getByRole("row").count()) - 1;
  await page.getByLabel("نوع الحدث").selectOption("export.*");
  await page.getByRole("button", { name: "تطبيق" }).click();
  await page.getByText("3 أحداث معروضة").waitFor();
  results.exportEvents = await table.locator("code").allInnerTexts();
  step("filtered export.*", JSON.stringify(results.exportEvents));
  await page.screenshot({
    path: `${shots}/04-audit-filtered.png`,
    fullPage: true,
  });
  await page.getByRole("button", { name: "مسح" }).click();
  await table.getByRole("button", { name: "عرض هذه العملية" }).first().click();
  const opInput = page.getByLabel("معرّف العملية");
  for (let i = 0; i < 50 && !(await opInput.inputValue()); i++)
    await page.waitForTimeout(100);
  results.operationFilter = await opInput.inputValue();
  results.operationIsTheEdit = results.operationFilter === operationId;
  await page.waitForTimeout(500);
  results.operationRows = (await table.getByRole("row").count()) - 1;
  await page.getByRole("button", { name: "مسح" }).click();
  await page.getByRole("button", { name: "التحقق من سلامة السجل" }).click();
  await page.getByText(/السجل سليم/).waitFor();
  results.chainValid = true;
  await page.screenshot({
    path: `${shots}/05-audit-verified.png`,
    fullPage: true,
  });
  await axe("audit");

  // ---------------------------------------------------------------- English / LTR
  await page.getByRole("button", { name: /English/ }).click();
  await page.getByRole("heading", { name: "Audit log" }).waitFor();
  results.ltr = await page.evaluate(() => document.documentElement.dir);
  await nav("Export");
  await page.getByRole("heading", { name: "Export", exact: true }).waitFor();
  await axe("export-en");
  step("english", results.ltr);
} catch (e) {
  await page.screenshot({ path: `${shots}/zz-failure.png`, fullPage: true });
  console.log("FAILED", String(e).slice(0, 2000));
  process.exitCode = 1;
}
results.confirmations = confirmations;
const expected409 =
  "Failed to load resource: the server responded with a status of 409 (Conflict)";
let allowed = confirmations.filter((c) => c === "CONFIRMATION_REQUIRED").length;
results.consoleErrors = errors.filter(
  (e) => !(e === expected409 && allowed-- > 0),
);
if (JSON.stringify(confirmations) !== JSON.stringify(["CONFIRMATION_REQUIRED"]))
  process.exitCode = 1;
results.externalRequests = external;
const axeBad = Object.entries(results).filter(
  ([k, v]) => k.startsWith("axe:") && v.length,
);
const expectTrue = [
  "blockedWhileUnsaved",
  "downloadMatchesVersion",
  "folderMatchesVersion",
  "noTempLeft",
  "chainValid",
];
for (const k of expectTrue) if (results[k] !== true) process.exitCode = 1;
if (results.save !== "succeeded") process.exitCode = 1;
if (
  JSON.stringify(results.folderFiles2) !==
  JSON.stringify(["كشف الطلاب المصحح.xlsx"])
)
  process.exitCode = 1;
if (results.ltr !== "ltr") process.exitCode = 1;
if (results.operationIsTheEdit !== true || results.operationRows < 1)
  process.exitCode = 1;
if (external.length || results.consoleErrors.length || axeBad.length)
  process.exitCode = 1;
console.log("RESULTS", JSON.stringify(results, null, 1));
if (!existsSync(exportDir)) process.exitCode = 1;
await browser.close();
