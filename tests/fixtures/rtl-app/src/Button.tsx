import { ChevronRight } from "lucide-react";
import { cn } from "./cn";
export function Button({ name, active }: { name: string; active: boolean }) {
  const label = "Hello " + name + " welcome back";
  const when = new Date().toLocaleDateString();
  return (
    <button
      style={{ marginLeft: 8, paddingRight: 4, textAlign: "left" }}
      className={cn("pl-3 pr-2 rounded-r", active && "text-right ml-auto")}
    >
      {label} {when} <ChevronRight />
    </button>
  );
}
