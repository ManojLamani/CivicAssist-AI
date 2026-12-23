import { test, expect, type Page } from "@playwright/test";

const id = "9ce55b04-68cc-49c8-b7ee-dd18698589e9";
async function setup(page: Page, role = "citizen") {
  const user = {
    id: "5fa477db-64e2-4938-ab7f-ce093768f5cc",
    email: "test@example.com",
    full_name: "Test Citizen",
    role_name: role,
  };
  let report = {
    id,
    title: "Broken road near the park",
    description: "A large pothole needs inspection near the park entrance.",
    location: "Park entrance, Test street",
    category: "roads",
    status: "submitted",
    created_at: "2026-01-02T10:00:00Z",
    department: null,
    approved_priority: null,
    analysis: null,
    history: [],
    allowed_statuses: ["acknowledged"],
  };
  const remarks: object[] = [];
  const posts: { path: string; body: Record<string, unknown> }[] = [];
  await page.route("**/*.tile.openstreetmap.org/**", (route) => route.abort());
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace("/api/v1/", "");
    const body = request.postDataJSON() ?? {};
    let data: unknown = [];
    let status = 200;
    if (request.method() === "OPTIONS") {
      await route.fulfill({
        status: 204,
        headers: {
          "Access-Control-Allow-Origin": "*",
          "Access-Control-Allow-Headers": "*",
          "Access-Control-Allow-Methods": "*",
        },
      });
      return;
    }
    if (request.method() !== "GET") posts.push({ path, body });
    if (path === "auth/login")
      data = {
        access_token: "test-access",
        refresh_token: "test-refresh",
        expires_in: 900,
      };
    else if (path === "auth/me" || path === "auth/register") data = user;
    else if (path === "auth/logout") {
      status = 204;
    } else if (path === "map/nearby")
      data =
        new URL(request.url()).searchParams.get("category") === "water_supply"
          ? []
          : [
              {
                id,
                category: "roads",
                status: "submitted",
                latitude: 12.972,
                longitude: 77.595,
                date: "2026-01-02",
              },
              {
                id: "e70ff7b2-31ce-4715-804b-ed145fa5d137",
                category: "roads",
                status: "submitted",
                latitude: 12.972,
                longitude: 77.595,
                date: "2026-01-02",
              },
            ];
    else if (path === "admin/departments")
      data = [{ id, name: "Roads", city: "Test City", is_active: true }];
    else if (path === "knowledge/benchmark")
      data = {
        cases: [{ question: "Test procedure?", relevant_ids: [id] }],
        k: 3,
      };
    else if (path === "knowledge/evaluate")
      data = {
        case_count: 1,
        k: 3,
        retrieval: { bm25: { metrics: { mrr: 1 }, warnings: [] } },
        review_counts: { answers: 1, claims: 2, citations: 1 },
        generation_metrics: {
          answer_relevance: 1,
          faithfulness: 0.5,
          citation_accuracy: 1,
        },
      };
    else if (path === "ai/config")
      data = { generation: false, embeddings: true, speech: false };
    else if (path === "dashboard")
      data = {
        total: 1,
        statuses: { submitted: 1 },
        categories: { roads: 1 },
        daily: [],
        monthly: [],
        departments: [],
        unread: 0,
      };
    else if (path === "ai/detect-duplicates")
      data = { items: [], warnings: [] };
    else if (path === "assistant/chat")
      data = {
        conversation_id: id,
        answer: "I cannot verify an answer from the available documents.",
        sources: [],
        mode: "insufficient_evidence",
        warnings: [],
      };
    else if (path.endsWith("/comments")) {
      if (request.method() === "POST") {
        remarks.push({
          id: "remark",
          kind: body.kind,
          text: body.text,
          author_role: role,
          created_at: report.created_at,
        });
        status = 201;
      }
      data = remarks;
    } else if (path.endsWith("/feedback")) data = null;
    else if (path.endsWith("/status")) {
      report = {
        ...report,
        status: body.status,
        allowed_statuses: ["in_progress"],
      };
      data = report;
    } else if (path.endsWith("/review")) {
      report = { ...report, approved_priority: body.priority };
      data = report;
    } else if (path === "complaints" && request.method() === "POST") {
      report = { ...report, ...body };
      data = report;
      status = 201;
    } else if (/^(admin\/|operator\/)?complaints$/.test(path))
      data = { items: [report], total: 1, offset: 0, limit: 20 };
    else if (path.endsWith(`complaints/${id}`)) data = report;
    await route.fulfill({
      status,
      json: status === 204 ? undefined : data,
      headers: { "Access-Control-Allow-Origin": "*" },
    });
  });
  return posts;
}
async function signIn(page: Page) {
  await page.goto("/login");
  await page.getByLabel("Email address").fill("test@example.com");
  await page.getByLabel("Password", { exact: true }).fill("long-test-password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Welcome, Test Citizen." }),
  ).toBeVisible();
}

test("citizen reviews a located report and tracks private remarks", async ({
  page,
}) => {
  const posts = await setup(page);
  await signIn(page);
  await page
    .getByRole("link", { name: "Report a civic issue", exact: true })
    .click();
  await page.getByLabel("Issue title").fill("Broken road near the park");
  await page
    .getByLabel("What needs attention?")
    .fill("A large pothole needs inspection near the park entrance.");
  await page.getByLabel("Category", { exact: true }).selectOption("roads");
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await page
    .getByLabel("Street, area or landmark")
    .fill("Park entrance, Test street");
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await expect(page.getByRole("status")).toContainText(
    "Choose the issue location",
  );
  await page.getByLabel("Latitude", { exact: true }).fill("12.9716");
  await page.getByLabel("Longitude", { exact: true }).fill("77.5946");
  await page.getByLabel("Longitude", { exact: true }).press("Enter");
  expect(posts.filter((row) => row.path === "complaints")).toHaveLength(0);
  await page
    .locator("form")
    .evaluate((form) => (form as HTMLFormElement).requestSubmit());
  await expect(page.getByRole("status")).toContainText(
    "Use Continue to review",
  );
  expect(posts.filter((row) => row.path === "complaints")).toHaveLength(0);
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await expect(
    page.getByText("Smart suggestions are unavailable.", { exact: false }),
  ).toBeVisible();
  expect(posts.filter((row) => row.path === "complaints")).toHaveLength(0);
  await page.screenshot({
    path: `test-results/citizen-review-${test.info().project.name}.png`,
    fullPage: true,
  });
  await page
    .getByRole("button", { name: "Submit complaint", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Your complaint is submitted." }),
  ).toBeVisible();
  expect(posts.find((row) => row.path === "complaints")?.body).toMatchObject({
    latitude: 12.9716,
    longitude: 77.5946,
    category: "roads",
  });
  await page
    .getByRole("link", { name: "Track complaint and evidence" })
    .click();
  await page
    .getByLabel("Message", { exact: true })
    .fill("Please inspect the park entrance.");
  await page.getByRole("button", { name: "Post message" }).click();
  await expect(
    page.getByText("Please inspect the park entrance.", { exact: true }),
  ).toBeVisible();
  expect(await page.evaluate(() => Object.keys(localStorage))).toEqual([]);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});

test("admin records a service scope against a reviewed passage", async ({
  page,
}) => {
  const posts = await setup(page, "administrator");
  await signIn(page);
  await page
    .getByRole("link", { name: "Manage departments", exact: true })
    .click();
  await page.getByRole("button", { name: "Edit Roads, Test City" }).click();
  await page.getByText("Review responsibilities for Roads").click();
  await page.getByLabel("Official passage UUID").fill(id);
  await page.getByLabel("Service scope").fill("Municipal road repairs");
  await page.getByRole("button", { name: "Save reviewed scope" }).click();
  await expect
    .poll(
      () => posts.find((row) => row.path.endsWith("/responsibilities"))?.body,
    )
    .toEqual({
      category: "roads",
      scope: "Municipal road repairs",
      chunk_id: id,
      expected_revision: null,
    });
});

test("admin loads reviewed cases and inspects answer scores", async ({
  page,
}) => {
  const posts = await setup(page, "administrator");
  await signIn(page);
  await page.getByRole("link", { name: "Knowledge", exact: true }).click();
  await page
    .getByRole("link", { name: "Evaluate retrieval and inspect passages" })
    .click();
  await page.getByRole("button", { name: "Load civic benchmark" }).click();
  const input = page.getByLabel("Reviewed gold cases (JSON array)");
  await expect(input).toHaveValue(/Test procedure/);
  const cases = JSON.parse(await input.inputValue());
  cases[0].review = {
    answer: "Example only",
    relevant: true,
    supported_claims: [true, false],
    citations: { [id]: true },
  };
  await input.fill(JSON.stringify(cases));
  await page.getByRole("button", { name: "Compare retrieval modes" }).click();
  await expect(page.getByText(/faithfulness ·/)).toContainText("50.0%");
  expect(posts.find((row) => row.path === "knowledge/evaluate")?.body).toEqual({
    cases,
    k: 3,
  });
});

test("admin reviews classification and requests information", async ({
  page,
}) => {
  const posts = await setup(page, "administrator");
  await signIn(page);
  await page
    .getByRole("link", { name: "Manage complaints", exact: true })
    .click();
  await page.getByRole("link", { name: "Broken road near the park" }).click();
  await page
    .getByLabel("Update note (visible to the citizen)")
    .fill("Reviewed citizen report.");
  await page.getByRole("button", { name: "Save status update" }).click();
  await expect(
    page.getByText("Status updated.", { exact: true }),
  ).toBeVisible();
  await page.getByLabel("Reviewed priority").selectOption("high");
  await page
    .getByLabel("Reason (visible to citizen)")
    .fill("Reviewed the photographed road damage.");
  await page.getByRole("button", { name: "Save review", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Save review", exact: true }),
  ).toBeEnabled();
  await page.getByLabel("Remark type").selectOption("information_request");
  await page
    .getByLabel("Message", { exact: true })
    .fill("Please confirm the nearest landmark.");
  await page.getByRole("button", { name: "Post message" }).click();
  await expect(
    page.getByText("Please confirm the nearest landmark.", { exact: true }),
  ).toBeVisible();
  expect(posts.find((row) => row.path.endsWith("/review"))?.body).toMatchObject(
    { priority: "high", expected_priority: null },
  );
});

test("citizen uses nearby list and receives honest missing evidence", async ({
  page,
}) => {
  await setup(page);
  await signIn(page);
  await page.getByRole("link", { name: "City view", exact: true }).click();
  await expect(page.locator(".cluster-count")).toHaveText("2");
  await page
    .getByRole("combobox", { name: "Category", exact: true })
    .selectOption("water_supply");
  await page.getByRole("button", { name: "Show accessible list" }).click();
  await expect(
    page.getByText("No geolocated reports match these filters."),
  ).toBeVisible();
  await page.getByRole("link", { name: "Civic assistant" }).click();
  await page
    .getByLabel("Your civic question (English, Hindi, or Kannada)")
    .fill("Which department handles roads?");
  await page.getByRole("button", { name: "Find guidance" }).click();
  await expect(
    page.getByText("I cannot verify an answer from the available documents.", {
      exact: true,
    }),
  ).toBeVisible();
});
