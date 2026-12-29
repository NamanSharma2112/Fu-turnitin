import AxeBuilder from "@axe-core/playwright";
import { test as base, expect, type Page } from "@playwright/test";

const PASSWORD = "correct horse battery";
const SECRET = "otters keep diaries"; // from the text of the sample thesis

/** Every test fails if the browser complains about anything, such as a blocked script or a crash. */
const test = base.extend<{ quiet: undefined }>({
  quiet: [
    async ({ page }, use) => {
      const complaints: string[] = [];
      page.on("pageerror", (error) => complaints.push(error.message));
      page.on("console", (message) => {
        // The browser reports every refused request, also the ones a test makes on purpose.
        const isRefusal = message.text().startsWith("Failed to load resource");
        if (["error", "warning"].includes(message.type()) && !isRefusal) complaints.push(message.text());
      });
      await use(undefined);
      expect(complaints).toEqual([]);
    },
    { auto: true },
  ],
});

async function signIn(page: Page, email: string, password = PASSWORD) {
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

async function startProject(page: Page, title: string) {
  await page.getByLabel("Title of the thesis or paper").fill(title);
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
}

const upload = (page: Page, file: string) =>
  page.getByLabel("File", { exact: true }).setInputFiles(`test-samples/${file}`);

/** Usable with a screen reader and a keyboard, readable, and nothing sticks out sideways. */
async function expectAccessible(page: Page) {
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map(({ id, nodes }) => [id, nodes.map(({ html }) => html)])).toEqual([]);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth),
  ).toBeLessThanOrEqual(0);
}

test("from the first draft to the second", async ({ page }) => {
  await page.goto("/");
  await expectAccessible(page);
  await signIn(page, "ann@example.org", "not the password");
  await expect(page.getByRole("alert")).toContainText("isn’t right");
  await signIn(page, "ann@example.org");
  await expect(page.getByRole("heading", { name: "Your projects" })).toBeVisible();
  await expectAccessible(page);

  const title = `Dangers of the northern shore, ${test.info().project.name}`;
  await startProject(page, title);
  await expectAccessible(page);
  await upload(page, "thesis.docx");

  // Before anything is sent, the author sees what was read.
  await expect(
    page.getByRole("heading", { name: "4 references and 4 citations in thesis.docx" }),
  ).toBeVisible();
  await expect(page.getByText("The ledger and the loom")).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("link", { name: "What was sent" }).click();
  await expect(page.getByRole("heading", { name: "Nothing has been sent" })).toBeVisible();
  await page.getByRole("link", { name: "References" }).click();

  await page.getByRole("button", { name: "Check 4 references" }).click();
  await expect(page.getByRole("progressbar")).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "3 of 4 references and 2 problems with citations need a look" }),
  ).toBeVisible({ timeout: 12_000 });
  await expectAccessible(page);

  const turtles = page.getByRole("article").filter({ hasText: "Turtles of the northern shore" });
  await expect(turtles.locator("mark")).toHaveText("2004");
  await expect(turtles).toContainText("2011 yours says 2004");
  await expect(page.getByText("“Okafor, 1999” is cited, but isn’t in the list.")).toBeVisible();
  const paragraph = /^Stings are dangerous .+ \(Frost, 2015\)\.$/; // short enough to be shown whole
  await expect(page.locator(".citations .soft").first()).toHaveText(paragraph);
  await expect(turtles.locator("details li")).toHaveText(paragraph);
  await page.getByRole("button", { name: "Verified 1" }).click();
  await expect(page.getByRole("article")).toHaveCount(1);
  await expect(page.getByRole("article")).toContainText("Optic neuropathy");

  // A reference nobody has: the author looks it up and writes down what they found.
  await page.getByRole("button", { name: "Couldn’t verify 1" }).click();
  const loom = page.getByRole("article");
  await expect(loom.getByRole("link", { name: "Google Scholar" })).toHaveAttribute(
    "href",
    /q=The%20ledger%20and%20the%20loom%20of%20Pennine%20memory$/,
  );
  await loom.getByRole("button", { name: "I checked this myself" }).click();
  await expect(loom.getByLabel("What did you find, and where?")).toBeFocused();
  await expectAccessible(page);
  await page.keyboard.type("I have the printed book here.");
  await page.keyboard.press("Enter");
  await expect(loom).toContainText("I have the printed book here.");
  await expect(loom.getByRole("button", { name: "Change" })).toBeFocused();
  await expect(page.getByRole("heading", { name: /^2 of 4 references/ })).toBeVisible();

  await page.getByRole("link", { name: "What was sent" }).click();
  await expect(page.getByRole("cell", { name: /Pennine memory\. Moorland Press/ })).toBeVisible();
  await expect(page.getByRole("main")).not.toContainText(SECRET);
  await expectAccessible(page);

  // The next draft: only what changed is looked up again, and the note is still there.
  await page.getByRole("button", { name: "Upload the next draft" }).click();
  await expectAccessible(page);
  await upload(page, "thesis, second draft.docx");
  await page.getByRole("button", { name: "Check 3 references" }).click();
  await expect(page.getByRole("heading", { name: "3 problems with citations need a look" })).toBeVisible({
    timeout: 12_000,
  });
  await expect(page.getByText("with 1 result carried over from an earlier check")).toBeVisible();
  await page.getByRole("button", { name: "Checked by hand 1" }).click();
  await expect(page.getByRole("article")).toContainText("I have the printed book here.");

  await page.getByLabel("Draft").selectOption({ index: 1 });
  await expect(page.getByText("A withdrawn study of cold water").first()).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Draft")).toHaveValue("1");

  await page.getByRole("button", { name: "Delete project" }).click();
  await expectAccessible(page);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Delete project" })).toBeFocused();
  await page.getByRole("button", { name: "Delete project" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
  await expect(page.getByRole("heading", { name: "Your projects" })).toBeVisible();
  await expect(page.getByRole("link", { name: title })).toHaveCount(0);
});

test("files that can’t be read say why", async ({ page }) => {
  await page.goto("/");
  await signIn(page, "bo@example.org");
  await startProject(page, "Files of all kinds");
  await page
    .getByLabel("File", { exact: true })
    .setInputFiles({ name: "thesis.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF") });
  await expect(page.getByRole("alert")).toContainText("“thesis.pdf” can’t be read yet");
  await page
    .getByLabel("File", { exact: true })
    .setInputFiles({ name: "huge.docx", mimeType: "", buffer: Buffer.alloc(1024 * 1024 + 1) });
  await expect(page.getByRole("alert")).toContainText("The limit is 1 MB");

  await upload(page, "broken.docx");
  await expect(page.getByRole("heading", { name: "This file couldn’t be read" })).toBeVisible();
  await expect(page.getByRole("alert")).toContainText(".docx");
  await expectAccessible(page);

  // A list from a reference manager works too, and then there are no citations to compare it with.
  await page.getByRole("button", { name: "Upload the next draft" }).click();
  await upload(page, "library.bib");
  await expect(page.getByRole("heading", { name: "1 reference in library.bib" })).toBeVisible();
});

test("someone else’s project stays hidden", async ({ page, browser }) => {
  await page.goto("/");
  await signIn(page, "ann@example.org");
  await startProject(page, "Only for Ann");
  const other = await (await browser.newContext()).newPage();
  await other.goto(page.url());
  await signIn(other, "bo@example.org");
  await expect(other.getByRole("alert")).toHaveText("This project doesn’t exist.");
  await expect(other.getByText("Only for Ann")).toHaveCount(0);
});

test("signing out elsewhere and signing in again", async ({ page, context }) => {
  await page.goto("/");
  await signIn(page, "bo@example.org");
  const title = `Two tabs, ${test.info().project.name}`;
  await startProject(page, title);

  // Signing in again in another tab replaces the token that this tab knows.
  const secondTab = await context.newPage();
  await secondTab.goto("/");
  await secondTab.getByRole("button", { name: "Sign out" }).click();
  await signIn(secondTab, "bo@example.org");
  await expect(secondTab.getByRole("heading", { name: "Your projects" })).toBeVisible();
  await page.getByRole("button", { name: "Rename" }).click();
  await page.getByLabel("Title").fill(`${title}, renamed`);
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("heading", { name: `${title}, renamed` })).toBeVisible();

  // Once the login is gone, the next step asks for it, and then leads back to the same page.
  await secondTab.getByRole("button", { name: "Sign out" }).click();
  await expect(secondTab.getByLabel("Password")).toBeVisible();
  await page.getByRole("link", { name: "Projects" }).click();
  await expect(page.getByLabel("Password")).toBeVisible();
  await signIn(page, "bo@example.org");
  await expect(page.getByRole("link", { name: `${title}, renamed` })).toBeVisible();
});

test("changing the password", async ({ page }) => {
  test.skip(test.info().project.name !== "desktop", "It changes the account, so it can only be done once");
  const fresh = "a much longer password";
  await page.goto("/account");
  await signIn(page, "cy@example.org");
  await page.getByLabel("Current password").fill(PASSWORD);
  await page.getByLabel("New password, at least 12 characters").fill(fresh);
  await page.getByLabel("New password again").fill("something else entirely");
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByRole("alert")).toContainText("aren’t the same");
  await page.getByLabel("New password again").fill(fresh);
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByRole("status")).toContainText("Your password is changed");
  await expectAccessible(page);
  await page.getByRole("button", { name: "Sign out" }).click();
  await signIn(page, "cy@example.org", fresh);
  await expect(page.getByRole("heading", { name: "Account" })).toBeVisible();
});

test("an address that leads nowhere", async ({ page }) => {
  await page.goto("/nowhere/at/all");
  await signIn(page, "ann@example.org");
  await expect(page.getByRole("heading", { name: "There is nothing here" })).toBeVisible();
  await expectAccessible(page);
});
