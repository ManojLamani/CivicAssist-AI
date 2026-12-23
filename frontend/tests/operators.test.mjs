import { afterEach, beforeEach, mock, test } from "node:test";
import assert from "node:assert/strict";
import { signIn, useAuth } from "../src/lib/auth.ts";
import { addOperator, listOperators, operatorSchema, removeOperator } from "../src/lib/operators.ts";

const departmentId = "63e0b8ae-7eb7-41c0-84b3-7c27c554c50f";
const user = { id: "c2a99674-c572-4ed5-a2c3-1b86c76c80eb", email: "operator@example.com", full_name: "Operator", role_name: "department_operator" };
const admin = { ...user, role_name: "administrator" };
const tokens = { access_token: "test-access", refresh_token: "test-refresh", expires_in: 900 };
const reply = (body, status = 200) => new Response(status === 204 ? null : JSON.stringify(body), { status });
beforeEach(() => useAuth.setState({ session: null }));
afterEach(() => mock.restoreAll());

test("operator email validation normalizes registered emails and rejects invalid values", () => {
  assert.deepEqual(operatorSchema.parse({ email: " OPERATOR@EXAMPLE.COM ", role_name: "administrator" }), { email: "operator@example.com" });
  for (const email of ["", "bad", "x".repeat(321) + "@example.com"]) assert.equal(operatorSchema.safeParse({ email }).success, false);
});

test("management lists, adds, and removes memberships with authenticated requests", async () => {
  const calls = [];
  mock.method(globalThis, "fetch", async (url, options) => {
    if (url.endsWith("/auth/login")) return reply(tokens);
    if (url.endsWith("/auth/me")) return reply(admin);
    assert.equal(options.headers.Authorization, "Bearer test-access");
    assert.equal(options.cache, "no-store");
    assert.ok(url.includes(`/admin/departments/${departmentId}/operators`));
    calls.push(options.method);
    if (options.method === "GET") {
      assert.ok(url.endsWith("?limit=20&offset=20"));
      return reply({ items: [user], total: 21, limit: 20, offset: 20 });
    }
    if (options.method === "POST") {
      assert.deepEqual(JSON.parse(options.body), { email: "operator@example.com" });
      return reply(user, 201);
    }
    assert.equal(options.method, "DELETE");
    assert.ok(url.endsWith(`/${user.id}`));
    assert.equal(options.body, undefined);
    return reply(undefined, 204);
  });
  await signIn({ email: admin.email, password: "long-test-password" });
  assert.equal((await listOperators(departmentId, 20)).total, 21);
  assert.deepEqual(await addOperator(departmentId, { email: " OPERATOR@EXAMPLE.COM " }), user);
  assert.equal(await removeOperator(departmentId, user.id), undefined);
  assert.deepEqual(calls, ["GET", "POST", "DELETE"]);
});

test("signed-out actions and invalid IDs do not make management requests", async () => {
  const fetch = mock.method(globalThis, "fetch", async () => { throw new Error("unexpected request"); });
  assert.throws(() => listOperators("../auth/me"));
  assert.throws(() => addOperator(departmentId, { email: "invalid" }));
  assert.throws(() => removeOperator(departmentId, "../auth/me"));
  await assert.rejects(listOperators(departmentId), /Sign in/);
  await assert.rejects(addOperator(departmentId, { email: user.email }), /Sign in/);
  await assert.rejects(removeOperator(departmentId, user.id), /Sign in/);
  assert.equal(fetch.mock.callCount(), 0);
});

test("missing account and protected-role conflicts show management-specific errors", async () => {
  mock.method(globalThis, "fetch", async url => reply(url.endsWith("/auth/login") ? tokens : admin));
  await signIn({ email: admin.email, password: "long-test-password" });
  mock.restoreAll();
  mock.method(globalThis, "fetch", async url => url.endsWith("/auth/me") ? reply(admin) : reply({}, 404));
  await assert.rejects(addOperator(departmentId, { email: user.email }), /registered account not found/);
  mock.restoreAll();
  mock.method(globalThis, "fetch", async url => url.endsWith("/auth/me") ? reply(admin) : reply({}, 409));
  await assert.rejects(addOperator(departmentId, { email: user.email }), /Administrator roles are protected/);
});
