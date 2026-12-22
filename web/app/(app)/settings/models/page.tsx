import { redirect } from "next/navigation";

/**
 * The model catalogue is the fourth tab of Models and providers. The old
 * address keeps working and lands on it.
 */
export default function ModelsPage() {
  redirect("/settings/llm?tab=catalogue");
}
