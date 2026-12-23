import { z } from "zod";
import { ApiError, authenticatedRequest } from "./auth.ts";

export const departmentSchema = z.object({
  name: z.string().trim().min(1, "Enter a department name.").max(160),
  city: z.string().trim().min(1, "Enter a city.").max(100),
  is_active: z.boolean(),
});
export type DepartmentInput = z.infer<typeof departmentSchema>;
export type ManagedDepartment = DepartmentInput & { id: string };

export function listManagedDepartments(): Promise<ManagedDepartment[]> {
  return authenticatedRequest("admin/departments?include_inactive=true");
}

export async function saveDepartment(input: DepartmentInput, original?: ManagedDepartment): Promise<ManagedDepartment> {
  const data = departmentSchema.parse(input);
  if (original) z.string().uuid().parse(original.id);
  try {
    return original ? await authenticatedRequest(`admin/departments/${original.id}`, {
      ...data, expected: { name: original.name, city: original.city, is_active: original.is_active },
    }, "PATCH") : await authenticatedRequest("admin/departments", data);
  } catch (error) {
    if (error instanceof ApiError && error.status === 409) throw new Error(original
      ? "The department changed or this name and city already exist. Refresh and review."
      : "A department with this name and city already exists.");
    if (error instanceof ApiError && error.status === 404) throw new Error("Department not found. Refresh the list.");
    throw error;
  }
}
