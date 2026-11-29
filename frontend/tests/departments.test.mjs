import { afterEach, beforeEach, mock, test } from "node:test";
import assert from "node:assert/strict";
import { signIn, useAuth } from "../src/lib/auth.ts";
import { departmentSchema, listManagedDepartments, saveDepartment } from "../src/lib/departments.ts";

const user = { id: "admin-1", email: "admin@example.com", full_name: "Administrator", role_name: "administrator" };
const tokens = { access_token: "test-access", refresh_token: "test-refresh", expires_in: 900 };
const input = { name: " Roads ", city: " Test City ", is_active: true };
const id = "63e0b8ae-7eb7-41c0-84b3-7c27c554c50f";
const reply = (body, status = 200) => new Response(JSON.stringify(body), { status });
beforeEach(() => useAuth.setState({ session: null }));
afterEach(() => mock.restoreAll());

test("department validation trims text, preserves inactive state, and rejects invalid fields", () => {
  assert.deepEqual(departmentSchema.parse({ ...input, is_active: false }), { name: "Roads", city: "Test City", is_active: false });
  for (const changes of [{ name: " " }, { city: " " }, { name: "x".repeat(161) }, { city: "x".repeat(101) }, { is_active: "false" }]) {
    assert.equal(departmentSchema.safeParse({ ...input, ...changes }).success, false);
  }
});

test("management requests include inactive departments and send only reviewed fields", async () => {
  const original = { id, name: " Roads ", city: " Test City ", is_active: false };
  const calls = [];
  mock.method(globalThis, "fetch", async (url, options) => {
    if (url.endsWith("/auth/login")) return reply(tokens);
    if (url.endsWith("/auth/me")) return reply(user);
    assert.equal(options.headers.Authorization, "Bearer test-access");
    assert.equal(options.cache, "no-store");
    if (options.method === "GET") {
      assert.ok(url.endsWith("/admin/departments?include_inactive=true"));
      return reply([original]);
    }
    calls.push({ method: options.method, body: JSON.parse(options.body) });
    assert.ok(url.endsWith(options.method === "PATCH" ? `/admin/departments/${id}` : "/admin/departments"));
    return reply({ id, ...departmentSchema.parse(input) }, options.method === "POST" ? 201 : 200);
  });
  await signIn({ email: user.email, password: "long-test-password" });
  assert.deepEqual(await listManagedDepartments(), [original]);
  await saveDepartment({ ...input, role_name: "administrator", id: "ignored" });
  await saveDepartment(input, original);
  assert.deepEqual(calls, [
    { method: "POST", body: { name: "Roads", city: "Test City", is_active: true } },
    { method: "PATCH", body: { name: "Roads", city: "Test City", is_active: true,
      expected: { name: " Roads ", city: " Test City ", is_active: false } } },
  ]);
});

test("signed-out and malformed-ID writes make no requests", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => { throw new Error("unexpected request"); });
  await assert.rejects(listManagedDepartments(), /Sign in/);
  await assert.rejects(saveDepartment(input), /Sign in/);
  await assert.rejects(saveDepartment(input, { ...input, id: "../auth/me" }));
  assert.equal(fetch.mock.callCount(), 0);
});

test("duplicate, stale, and missing departments show management-specific errors", async () => {
  mock.method(globalThis, "fetch", async url => reply(url.endsWith("/auth/login") ? tokens : user));
  await signIn({ email: user.email, password: "long-test-password" });
  mock.restoreAll();
  mock.method(globalThis, "fetch", async url => url.endsWith("/auth/me") ? reply(user) : reply({}, 409));
  await assert.rejects(saveDepartment(input), /already exists/);
  await assert.rejects(saveDepartment(input, { ...input, id }), /Refresh and review/);
  mock.restoreAll();
  mock.method(globalThis, "fetch", async url => url.endsWith("/auth/me") ? reply(user) : reply({}, 404));
  await assert.rejects(saveDepartment(input, { ...input, id }), /Department not found/);
});

test("an account change during validation cannot write with a different session", async () => {
  let requests = 0;
  mock.method(globalThis, "fetch", async url => {
    if (url.endsWith("/auth/login")) return reply(tokens);
    return reply(user);
  });
  await signIn({ email: user.email, password: "long-test-password" });
  mock.restoreAll();
  mock.method(globalThis, "fetch", async url => {
    assert.ok(url.endsWith("/auth/me"));
    requests++;
    useAuth.setState({ session: null });
    return reply(user);
  });
  await assert.rejects(saveDepartment(input), /session changed/);
  assert.equal(requests, 1);
});
