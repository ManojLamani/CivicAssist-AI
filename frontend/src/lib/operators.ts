import { z } from "zod";
import { ApiError, authenticatedRequest, type User } from "./auth.ts";

export const operatorSchema = z.object({ email: z.string().trim().toLowerCase().email("Enter a registered email address.").max(320) });
export type OperatorInput = z.infer<typeof operatorSchema>;
export type OperatorPage = { items: User[]; total: number; limit: number; offset: number };
const uuid = z.string().uuid();

async function operatorRequest<T>(path: string, body?: object, method?: "DELETE"): Promise<T> {
  try { return await authenticatedRequest<T>(path, body, method); }
  catch (error) {
    if (error instanceof ApiError && error.status === 404) throw new Error("Department or registered account not found. Check the email and refresh departments.");
    if (error instanceof ApiError && error.status === 409) throw new Error("Use an active department and a citizen with no memberships, or an existing operator. Administrator roles are protected.");
    throw error;
  }
}

export function listOperators(departmentId: string, offset = 0): Promise<OperatorPage> {
  uuid.parse(departmentId);
  return operatorRequest(`admin/departments/${departmentId}/operators?limit=20&offset=${offset}`);
}

export function addOperator(departmentId: string, input: OperatorInput): Promise<User> {
  uuid.parse(departmentId);
  return operatorRequest(`admin/departments/${departmentId}/operators`, operatorSchema.parse(input));
}

export function removeOperator(departmentId: string, operatorId: string): Promise<void> {
  uuid.parse(departmentId); uuid.parse(operatorId);
  return operatorRequest(`admin/departments/${departmentId}/operators/${operatorId}`, undefined, "DELETE");
}
